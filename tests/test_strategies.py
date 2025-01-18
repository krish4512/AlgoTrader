import sys
import os

# Add the project root to the Python path
sys.path.append(os.path.abspath(os.path.join(os.path.dirname(__file__), '../strategies')))

import unittest
import pandas as pd
from simple_strategy import SimpleStrategy  # Adjust import based on your project structure

class TestSimpleStrategy(unittest.TestCase):
    def setUp(self):
        # Initialize the SimpleStrategy instance
        self.strategy = SimpleStrategy()

    def test_should_buy_true(self):
        # Mock data where the closing price is below $150
        mock_data = pd.DataFrame({
            'close': [160, 155, 145]  # Last closing price is 145
        })

        # Call the method
        result = self.strategy.should_buy(mock_data)

        # Assert the result is True
        self.assertTrue(result)

    def test_should_buy_false(self):
        # Mock data where the closing price is above $150
        mock_data = pd.DataFrame({
            'close': [160, 155, 152]  # Last closing price is 152
        })

        # Call the method
        result = self.strategy.should_buy(mock_data)

        # Assert the result is False
        self.assertFalse(result)

    def test_should_sell_true(self):
        # Mock data where the closing price is above $200
        mock_data = pd.DataFrame({
            'close': [190, 195, 210]  # Last closing price is 210
        })

        # Call the method
        result = self.strategy.should_sell(mock_data)

        # Assert the result is True
        self.assertTrue(result)

    def test_should_sell_false(self):
        # Mock data where the closing price is below $200
        mock_data = pd.DataFrame({
            'close': [190, 195, 198]  # Last closing price is 198
        })

        # Call the method
        result = self.strategy.should_sell(mock_data)

        # Assert the result is False
        self.assertFalse(result)

if __name__ == "__main__":
    unittest.main()