from app.jam_v3.stt.ratelimit import TokenBucket


class FakeClock:
    def __init__(self):
        self.t = 0.0

    def __call__(self):
        return self.t

    def sleep(self, s):
        self.t += s


def test_bucket_allows_burst_then_paces_at_rate():
    clk = FakeClock()
    b = TokenBucket(60, clock=clk, sleep=clk.sleep)
    for _ in range(60):
        assert b.acquire() == 0
    waited = b.acquire()  # 61st request in the same minute waits ~1 s
    assert 0.99 <= waited <= 1.01
    for _ in range(9):
        b.acquire()
    assert 9.9 <= clk.t <= 10.1  # 70 requests ≈ 60 burst + 10 s at 1 req/s
