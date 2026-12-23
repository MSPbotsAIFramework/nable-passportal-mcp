from typing import Any

import httpx

# Fixed by Passportal's own API contract (not user-configurable, unlike the
# gateway-mode credential headers this container itself exposes): the bearer
# access token obtained via auth.get_access_token is sent as x-access-token.
ACCESS_TOKEN_HEADER = "x-access-token"


class PassportalError(Exception):
    def __init__(self, status_code: int, message: str):
        self.status_code = status_code
        super().__init__(f"Passportal API error {status_code}: {message}")


class PassportalClient:
    """Async httpx client wrapping the N-able Passportal REST API (v2).

    Authentication uses the ``x-access-token`` header, carrying a short-lived
    access token obtained via the HMAC client-credentials exchange in
    ``auth.py`` (never the long-lived Access Key / Secret Access Key). The
    base URL is the customer instance root (e.g.
    ``https://instance.passportalmsp.com``); the ``/api/v2`` version prefix is
    included in the paths passed to the request methods.
    """

    def __init__(self, access_token: str, base_url: str):
        self._token = access_token
        self._base_url = base_url.rstrip("/")

    def _headers(self) -> dict[str, str]:
        return {
            ACCESS_TOKEN_HEADER: self._token,
            "Content-Type": "application/json",
        }

    def _clean_params(self, params: dict | None) -> dict:
        if not params:
            return {}
        return {k: v for k, v in params.items() if v is not None}

    async def get(self, path: str, params: dict | None = None) -> Any:
        async with httpx.AsyncClient() as client:
            resp = await client.get(
                f"{self._base_url}{path}",
                headers=self._headers(),
                params=self._clean_params(params),
            )
            self._raise_for_status(resp)
            return resp.json() if resp.status_code != 204 else None

    def _raise_for_status(self, resp: httpx.Response) -> None:
        if resp.status_code >= 400:
            try:
                detail = resp.json()
            except Exception:
                detail = resp.text
            raise PassportalError(resp.status_code, str(detail))


class GeneratedClient:
    """Adapter for spec-generated tools (tools/generated.py): one generic request.

    `provider` is a PassportalClient or an async callable returning one (or None when no
    credentials are configured). Every request is sent exactly once (no retries), so a
    write can never run twice.
    """

    def __init__(self, provider) -> None:
        self._provider = provider

    async def request(self, method: str, path: str, *, params=None, json_body=None, headers=None, side_effect: bool = False,
                      strict_write: bool = False, plain_secret: bool = False, **_unused: Any) -> Any:
        if not path.startswith("/"):
            raise PassportalError(400, "Invalid path")
        write = method.upper() != "GET" or side_effect
        client = self._provider
        if not isinstance(client, PassportalClient):
            try:
                client = await self._provider()
            except Exception as exc:  # token exchange failure (bad key / unreachable instance)
                raise PassportalError(getattr(exc, "status_code", None) or 401, "Passportal authentication failed") from exc
        if client is None:
            raise PassportalError(401, "No Passportal credentials configured")
        async with httpx.AsyncClient(timeout=30.0, follow_redirects=False) as http:
            resp = await http.request(
                method,
                f"{client._base_url}{path}",  # noqa: SLF001 - same package
                headers={**client._headers(), **(headers or {})},  # noqa: SLF001
                params=client._clean_params(params),  # noqa: SLF001
                json=json_body,
            )
        if write and 300 <= resp.status_code < 400:  # a redirect is never followed and never a confirmation
            raise PassportalError(resp.status_code, "Unexpected redirect")
        if plain_secret and resp.status_code >= 500:  # an error body of a secret-returning tool may echo the secret
            raise PassportalError(resp.status_code, "request refused or failed (details withheld)")
        client._raise_for_status(resp)  # noqa: SLF001
        if resp.status_code == 204:
            return {"no_content": True} if write else None
        if not resp.content:
            return None
        try:
            return resp.json()
        except ValueError:
            if plain_secret:  # never echo a body that may hold the secret
                raise PassportalError(502, "non-JSON answer (details withheld)")
            return {"raw_response": resp.text[:2000]}
