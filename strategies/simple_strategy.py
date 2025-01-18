class SimpleStrategy:
    def should_buy(self, data):
        # Example: Buy if the closing price is below $150
        return data['close'].iloc[-1] < 150

    def should_sell(self, data):
        # Example: Sell if the closing price is above $200
        return data['close'].iloc[-1] > 200