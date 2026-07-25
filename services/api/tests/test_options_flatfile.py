"""Options flat-file contract parser + day aggregator — pure, no S3/DB. See app/evals/options_flatfile.py."""
from app.evals import options_flatfile as of


def test_parse_contract():
    assert of.parse_contract("O:A260618C00115000") == ("A", "C", 115.0)
    assert of.parse_contract("O:SPY241220P00500000") == ("SPY", "P", 500.0)
    assert of.parse_contract("O:BRKB260116C00450000") == ("BRKB", "C", 450.0)


def test_parse_contract_malformed():
    assert of.parse_contract("AAPL") is None                     # not an option ticker
    assert of.parse_contract("O:SHORT") is None                  # too short
    assert of.parse_contract("O:SPY241220X00500000") is None     # bad type char


def test_aggregate_day():
    csv = "\n".join([
        "ticker,volume,open,close,high,low,window_start,transactions",
        "O:SPY241220C00500000,100,1,2,3,0.5,0,10",   # SPY call 100
        "O:SPY241220P00480000,300,1,2,3,0.5,0,10",   # SPY put 300
        "O:SPY241220C00510000,50,1,2,3,0.5,0,10",    # SPY call 50
        "O:AAPL241220P00190000,40,1,2,3,0.5,0,10",   # AAPL put 40
        "O:AAPL241220C00200000,0,1,2,3,0.5,0,10",    # AAPL call 0 -> filtered (MIN_CONTRACT_VOL)
        "GARBAGE,10,1,2,3,0.5,0,10",                  # non-option -> skipped
    ])
    agg = of.aggregate_day(csv)
    assert agg["SPY"] == {"call_vol": 150, "put_vol": 300, "n_call": 2, "n_put": 1}
    assert agg["AAPL"] == {"call_vol": 0, "put_vol": 40, "n_call": 0, "n_put": 1}


def test_aggregate_empty():
    assert of.aggregate_day("") == {}
