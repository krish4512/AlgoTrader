import alpaca_trade_api as tradeapi
import json

with open('config/secrets.json') as f:
    secrets = json.load(f)

api_key = secrets['api_key']
api_secret = secrets['api_secret']
base_url = "https://paper-api.alpaca.markets"  # Make sure to use the paper trading URL

api = tradeapi.REST(api_key, api_secret, base_url, api_version='v2')

try:
    account = api.get_account()
    print(account)
except Exception as e:
    print(f"Error: {e}")