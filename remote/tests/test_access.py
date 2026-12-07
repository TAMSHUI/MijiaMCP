import asyncio
import time
import unittest

import httpx
import jwt
from cryptography.hazmat.primitives.asymmetric import rsa
from starlette.responses import JSONResponse

from mijia_mcp_http.access import CloudflareAccessGuard, CloudflareAccessVerifier

ISSUER = "https://fixture.cloudflareaccess.com"
AUDIENCE = "fixture-audience"
EMAIL = "user@fixture.invalid"


def jwk(key, kid):
    return jwt.algorithms.RSAAlgorithm.to_jwk(key.public_key(), as_dict=True) | {
        "kid": kid, "use": "sig", "alg": "RS256",
    }


class AccessTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.first = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        self.second = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        self.keys = [jwk(self.first, "first")]
        self.clock = 100.0
        self.fetches = 0
        self.response = None
        self.forwarded = 0

        def fetch(request):
            self.fetches += 1
            self.assertEqual(str(request.url), f"{ISSUER}/cdn-cgi/access/certs")
            return self.response if self.response is not None else httpx.Response(200, json={"keys": self.keys})

        self.key_client = httpx.AsyncClient(transport=httpx.MockTransport(fetch))
        self.verifier = CloudflareAccessVerifier(
            issuer=ISSUER, audience=AUDIENCE, email=EMAIL, client=self.key_client,
            clock=lambda: self.clock, cache_seconds=300, refresh_seconds=30,
        )

        async def app(scope, receive, send):
            self.forwarded += 1
            await JSONResponse({"ok": True})(scope, receive, send)

        self.client = httpx.AsyncClient(
            transport=httpx.ASGITransport(app=CloudflareAccessGuard(app, self.verifier)),
            base_url="http://fixture",
        )

    async def asyncTearDown(self):
        await self.client.aclose()
        await self.key_client.aclose()

    def token(self, *, key=None, kid="first", overrides=None, remove=()):
        now = int(time.time())
        claims = {
            "iss": ISSUER, "aud": AUDIENCE, "sub": "fixture-user", "email": EMAIL,
            "iat": now, "nbf": now - 1, "exp": now + 60,
        }
        claims.update(overrides or {})
        for field in remove:
            del claims[field]
        return jwt.encode(claims, key or self.first, algorithm="RS256", headers={"kid": kid})

    async def request(self, token):
        return await self.client.post("/MijiaMCP", headers={"Cf-Access-Jwt-Assertion": token})

    async def test_signed_matching_assertion_is_required(self):
        self.assertEqual((await self.client.post("/MijiaMCP")).status_code, 401)
        self.assertEqual(self.fetches, 0)
        responses = await asyncio.gather(*(self.request(self.token()) for _ in range(10)))
        self.assertEqual([item.status_code for item in responses], [200] * 10)
        self.assertEqual(self.fetches, 1)
        self.assertEqual(self.forwarded, 10)

    async def test_invalid_claims_signature_algorithms_and_duplicate_headers_are_denied(self):
        now = int(time.time())
        tokens = [
            self.token(key=self.second),
            self.token(overrides={"iss": "https://wrong.cloudflareaccess.com"}),
            self.token(overrides={"aud": "wrong"}),
            self.token(overrides={"email": "other@fixture.invalid"}),
            self.token(overrides={"sub": ""}),
            self.token(overrides={"exp": now - 120}),
            self.token(overrides={"nbf": now + 120}),
            self.token(overrides={"iat": now + 120}),
            self.token(overrides={"iat": []}),
            self.token(remove=("exp",)),
            self.token(remove=("sub",)),
            jwt.encode({"sub": "fixture"}, key=None, algorithm="none", headers={"kid": "first"}),
            "not-a-token",
        ]
        for token in tokens:
            self.assertEqual((await self.request(token)).status_code, 401)
        valid = self.token()
        response = await self.client.post(
            "/MijiaMCP", headers=[("Cf-Access-Jwt-Assertion", valid), ("Cf-Access-Jwt-Assertion", valid)],
        )
        self.assertEqual(response.status_code, 401)
        self.assertEqual(self.forwarded, 0)

    async def test_key_rotation_and_unavailable_expired_keys_fail_closed(self):
        self.assertEqual((await self.request(self.token())).status_code, 200)
        self.keys.append(jwk(self.second, "second"))
        rotated = self.token(key=self.second, kid="second")
        self.assertEqual((await self.request(rotated)).status_code, 401)
        self.clock += 31
        self.assertEqual((await self.request(rotated)).status_code, 200)
        self.assertEqual(self.fetches, 2)
        self.clock += 301
        self.response = httpx.Response(503)
        self.assertEqual((await self.request(self.token())).status_code, 503)