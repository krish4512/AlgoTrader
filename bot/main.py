import sys
import os

# Add the project root to the Python path
sys.path.append(os.path.abspath(os.path.join(os.path.dirname(__file__), '..')))

import json
from datetime import datetime
from data_fetcher import DataFetcher
from trader import Trader
from logger import setup_logger
from strategies.simple_strategy import SimpleStrategy

# Load settings and secrets
with open('config/settings.json') as f:
    settings = json.load(f)
with open('config/secrets.json') as f:
    secrets = json.load(f)

logger = setup_logger('data/logs/trading.log')

def main():
    logger.info("Starting trading bot...")

    fetcher = DataFetcher(secrets['api_key'], secrets['api_secret'], settings['base_url'])
    trader = Trader(secrets['api_key'], secrets['api_secret'], settings['base_url'])

    # Example action
    account_info = fetcher.get_account_info()
    logger.info(f"Account: status={account_info.status} cash={account_info.cash} equity={account_info.equity}")

    # Buy 1 stock from AAPL as an example
    trader.buy_stock('AAPL', 1)
    logger.info("Executed buy order for AAPL")

    # Fetch historical data
    historical_data = fetcher.get_historical_data('AAPL', '2023-01-01', '2023-12-31')
    logger.info(f"Fetched historical data: {len(historical_data)} rows")

    # Snapshot for the dashboard (bot/dashboard.py)
    with open('data/latest.json', 'w') as f:
        json.dump({
            'updated': datetime.now().isoformat(timespec='seconds'),
            'account': account_info._raw,
            'symbol': 'AAPL',
            'bars': json.loads(historical_data.tail(20).reset_index().to_json(orient='records', date_format='iso')),
        }, f)

    strategy = SimpleStrategy()
    if strategy.should_buy(historical_data):
        trader.buy_stock('AAPL', 1)
        logger.info("Buy signal triggered for AAPL")
    elif strategy.should_sell(historical_data):
        trader.sell_stock('AAPL', 1)
        logger.info("Sell signal triggered for AAPL")

if __name__ == "__main__":
    main()