# Placeholder adapter so you can swap data providers later without touching engines.
import yfinance as yf

def get_ticker(symbol: str):
    return yf.Ticker(symbol)
