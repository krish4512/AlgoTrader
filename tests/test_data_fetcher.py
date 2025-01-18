import sys
import os

# Add the project root to the Python path
sys.path.append(os.path.abspath(os.path.join(os.path.dirname(__file__), '../bot')))

import unittest
from unittest.mock import MagicMock
from alpaca_trade_api.rest import REST, TimeFrame
from data_fetcher import DataFetcher  # Adjust the import as per your project structure
import pandas as pd

class TestDataFetcher(unittest.TestCase):
    def setUp(self):
        # Mock API key, secret, and base URL
        self.api_key = "mock_api_key"
        self.api_secret = "mock_api_secret"
        self.base_url = "https://paper-api.alpaca.markets"
        
        # Initialize DataFetcher with mock credentials
        self.fetcher = DataFetcher(self.api_key, self.api_secret, self.base_url)
        
        # Mock the REST API object
        self.fetcher.api = MagicMock(spec=REST)

    def test_get_historical_data(self):
        # Mock input parameters
        symbol = "AAPL"
        start = "2023-01-01"
        end = "2023-12-31"
        timeframe = "day"
        
        # Create a mock DataFrame to simulate bar data
        mock_data = pd.DataFrame({
            'time': ['2023-01-01T00:00:00Z', '2023-01-02T00:00:00Z'],
            'open': [100, 102],
            'high': [110, 112],
            'low': [99, 101],
            'close': [105, 107],
            'volume': [1000, 1200]
        })
        mock_data.index = pd.to_datetime(mock_data['time'])
        
        # Mock the get_bars method to return an object with a .df property
        mock_bars = MagicMock()
        mock_bars.df = mock_data
        self.fetcher.api.get_bars.return_value = mock_bars
        
        # Call the method
        result = self.fetcher.get_historical_data(symbol, start, end, timeframe)
        
        # Assert that the `get_bars` method was called with correct parameters
        self.fetcher.api.get_bars.assert_called_once_with(symbol, TimeFrame.Day, start=start, end=end)
        
        # Assert that the result matches the mock DataFrame
        pd.testing.assert_frame_equal(result, mock_data)

    def test_get_account_info(self):
        # Mock account info
        mock_account = MagicMock()
        mock_account.id = "mock_id"
        mock_account.status = "ACTIVE"
        self.fetcher.api.get_account.return_value = mock_account
        
        # Call the method
        account_info = self.fetcher.get_account_info()
        
        # Assert that `get_account` was called once
        self.fetcher.api.get_account.assert_called_once()
        
        # Assert the returned account matches the mock
        self.assertEqual(account_info.id, "mock_id")
        self.assertEqual(account_info.status, "ACTIVE")

if __name__ == "__main__":
    unittest.main()