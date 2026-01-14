import unittest

from bot.utils.async_utils import run_blocking


class TestRunBlocking(unittest.IsolatedAsyncioTestCase):
    async def test_run_blocking_returns_value(self) -> None:
        result = await run_blocking(lambda: "ok", timeout=1, retries=0)
        self.assertEqual(result, "ok")

    async def test_run_blocking_retries_then_succeeds(self) -> None:
        calls = {"count": 0}

        def flaky() -> str:
            if calls["count"] < 2:
                calls["count"] += 1
                raise ValueError("boom")
            return "ok"

        result = await run_blocking(flaky, timeout=1, retries=2, backoff=0)
        self.assertEqual(result, "ok")
        self.assertEqual(calls["count"], 2)

    async def test_run_blocking_raises_last_error(self) -> None:
        def always_fails() -> None:
            raise RuntimeError("nope")

        with self.assertRaises(RuntimeError):
            await run_blocking(always_fails, timeout=1, retries=1, backoff=0)


if __name__ == "__main__":
    unittest.main()
