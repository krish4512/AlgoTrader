import sys
import os

# Add the project root to the Python path
sys.path.append(os.path.abspath(os.path.join(os.path.dirname(__file__), '../bot')))

import unittest
from unittest.mock import MagicMock
from trader import Trader  # Adjust the import as per your project structure


class TestTrader(unittest.TestCase):
    def setUp(self):
        # Mock API key, secret, and base URL
        self.api_key = "mock_api_key"
        self.api_secret = "mock_api_secret"
        self.base_url = "https://paper-api.alpaca.markets"

        # Initialize Trader with mock credentials
        self.trader = Trader(self.api_key, self.api_secret, self.base_url)

        # Mock the REST API object
        self.trader.api = MagicMock()

    def test_buy_stock(self):
        # Mock parameters
        symbol = "AAPL"
        qty = 10

        # Mock the return value of submit_order
        mock_response = {
            'id': 'mock_order_id',
            'symbol': symbol,
            'qty': qty,
            'side': 'buy',
            'type': 'market',
            'time_in_force': 'gtc',
            'status': 'accepted'
        }
        self.trader.api.submit_order.return_value = mock_response

        # Call the method
        result = self.trader.buy_stock(symbol, qty)

        # Assert that submit_order was called with correct parameters
        self.trader.api.submit_order.assert_called_once_with(
            symbol=symbol, qty=qty, side='buy', type='market', time_in_force='gtc'
        )

        # Assert that the result matches the mock response
        self.assertEqual(result, mock_response)

    def test_sell_stock(self):
        # Mock parameters
        symbol = "AAPL"
        qty = 5

        # Mock the return value of submit_order
        mock_response = {
            'id': 'mock_order_id',
            'symbol': symbol,
            'qty': qty,
            'side': 'sell',
            'type': 'market',
            'time_in_force': 'gtc',
            'status': 'accepted'
        }
        self.trader.api.submit_order.return_value = mock_response

        # Call the method
        result = self.trader.sell_stock(symbol, qty)

        # Assert that submit_order was called with correct parameters
        self.trader.api.submit_order.assert_called_once_with(
            symbol=symbol, qty=qty, side='sell', type='market', time_in_force='gtc'
        )

        # Assert that the result matches the mock response
        self.assertEqual(result, mock_response)


if __name__ == "__main__":
    unittest.main()