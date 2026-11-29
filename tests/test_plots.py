import matplotlib

matplotlib.use("Agg")

import pandas as pd  # noqa: E402
import pytest  # noqa: E402

from qubitdb import load_tables, plots  # noqa: E402


def test_time_values_bases():
    df = pd.DataFrame({"year": [2020, 2021, 2022], "date_published": [2020.5, None, None],
                       "date_arxiv": [2019.9, 2021.2, None], "is_published": [True, False, True]})
    pub = plots.time_values(df, "published")
    assert pub[0] == 2020.5 and pub[1] == 2021.2 and 2022 < pub[2] < 2023
    arx = plots.time_values(df, "arxiv")
    assert arx[0] == 2019.9 and arx[1] == 2021.2 and 2022 < arx[2] < 2023
    with pytest.raises(ValueError):
        plots.time_values(df, "bogus")


@pytest.mark.parametrize("name", list(plots.FIGURES))
@pytest.mark.parametrize("basis", plots.TIME_BASES)
def test_every_figure_renders(name, basis):
    fig = plots.FIGURES[name](load_tables(), basis)
    matplotlib.pyplot.close(fig)


def test_vs_time_any_column():
    t = load_tables()
    for table, col in [("qubits", "T2_echo_us"), ("gates", "duration_ns"), ("resonators", "Qi_high_power")]:
        matplotlib.pyplot.close(plots.vs_time(t[table], col, by="substrate"))
