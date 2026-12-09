"""Parser test against a trimmed copy of Screener.in's page structure (offline)."""
from unittest.mock import patch

from kitealgo.data import live

PAGE = """
<html><body>
<ul id="top-ratios">
  <li><span class="name">Market Cap</span><span class="number">12,345</span></li>
  <li><span class="name">Stock P/E</span><span class="number">24.0</span></li>
  <li><span class="name">ROCE</span><span class="number">21.5</span> %</li>
  <li><span class="name">ROE</span><span class="number">18.2</span> %</li>
</ul>
<table class="ranges-table"><tr><th>Compounded Profit Growth</th></tr>
  <tr><td>10 Years:</td><td>15%</td></tr><tr><td>3 Years:</td><td>20%</td></tr><tr><td>TTM:</td><td>30%</td></tr></table>
<section id="ratios"><table>
  <tr><td>Debtor Days</td><td>80</td><td>70</td><td>65</td></tr></table></section>
<section id="shareholding"><table>
  <tr><td>Promoters +</td><td>50.0%</td><td>50.5%</td><td>51.0%</td></tr></table></section>
<p>Pledged percentage 2.5</p>
</body></html>
"""


class Resp:
    status_code = 200
    text = PAGE


def test_parse_screener_page():
    with patch.object(live.requests, "get", return_value=Resp()):
        f = live.scrape_screener("TEST")
    assert f["roe"] == 18.2 and f["roce"] == 21.5 and f["pe"] == 24.0
    assert f["profit_growth_3y"] == 20 and f["profit_growth_yoy"] == 30
    assert abs(f["peg"] - 1.2) < 1e-9
    assert f["promoter_holding"] == 51.0 and f["promoter_change_3y"] == 1.0
    assert f["debtor_days"] == 65 and f["debtor_days_change"] == -5
    assert f["pledge_pct"] == 2.5
