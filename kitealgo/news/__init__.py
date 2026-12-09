"""News sentiment interface. Plug in a source to activate S15.

Until the real engine is built this module returns neutral answers:
market mood "green", no company blocks, no sentiment. Strategies already call
these hooks, so plugging in the real engine needs no strategy changes.
"""


class NeutralNews:
    active = False

    def market_mood(self, date):
        return "green"          # green | amber | red

    def company_block(self, symbol, date):
        return None             # or a reason string to block a buy

    def sentiment(self, symbol, date):
        return None             # -1..1 once the engine exists
