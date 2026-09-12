"""Driver labels read as the company's line (legibility pass 0)."""
from app.engines.drivers.labels import humanize_label


def test_labels_drop_the_ids_the_suffixes_and_the_doubled_words():
    assert humanize_label("total_growth", "total_growth") == "Revenue"
    assert humanize_label("Total revenue revenue growth", "x") == "Revenue"
    assert humanize_label("Data Center revenue growth", "x") == "Data Center revenue"
    assert humanize_label("Semiconductor solutions revenue growth YoY", "x") == "Semiconductor solutions revenue"
    assert humanize_label("Online Stores net sales growth", "x") == "Online Stores net sales"
    assert humanize_label("Server products and cloud services revenue growth", "x") == "Server products and cloud services revenue"
    assert humanize_label("Ad impressions", "x") == "Ad impressions"
    assert humanize_label("GAAP operating expenses to revenue", "x") == "GAAP operating expenses to revenue"
    assert humanize_label(None, "data_center_revenue_growth") == "Data center revenue"
    assert humanize_label("", None) == ""
