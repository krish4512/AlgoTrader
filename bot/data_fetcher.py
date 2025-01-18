from alpaca_trade_api.rest import REST, TimeFrame

class DataFetcher:
    def __init__(self, api_key, api_secret, base_url):
        self.api = REST(api_key, api_secret, base_url, api_version='v2')

    def get_historical_data(self, symbol, start, end, timeframe='day'):
        # Map the string timeframe to Alpaca's TimeFrame object
        timeframe_map = {
            'minute': TimeFrame.Minute,
            'hour': TimeFrame.Hour,
            'day': TimeFrame.Day
        }
        alpaca_timeframe = timeframe_map.get(timeframe.lower(), TimeFrame.Day)

        # Use the `get_bars` method to fetch historical data
        bars = self.api.get_bars(symbol, alpaca_timeframe, start=start, end=end)
        return bars.df  # Convert the result to a pandas DataFrame

    def get_account_info(self):
        # Fetch and return account information
        return self.api.get_account()