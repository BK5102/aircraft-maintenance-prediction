"""Write the small synthetic NGAFID fixture used by the tests.

The files copy the structure of the real 2days subset (same file names, same
header columns, same pickle layout: a dict of Master Index to a float16,
Fortran-ordered array of shape (seconds, 23)). The values are synthetic.

Run from the repository root:  uv run python tests/fixtures/make_fixtures.py
"""

import pickle
from pathlib import Path

import numpy as np

OUT = Path(__file__).resolve().parent / "2days"

HEADER = (
    "Master Index,before_after,date_diff,flight_length,label,hierarchy,fold,class,"
    "target_class,hclass,number_flights_before\n"
)
HEADER += """1,1,-1,8.0,intake gasket leak/damage,,0,10,10,0,0
2,1,-2,6.0,intake gasket leak/damage,,0,10,10,0,3
7,0,1,10.0,intake gasket leak/damage,,1,10,0,0,-1
9,1,-1,5.0,baffle seal loose/damage,baffle,2,19,19,1,0
11,0,2,12.0,baffle seal loose/damage,baffle,3,19,0,0,-1
20,0,1,7.0,engine run rough,engine,4,7,0,0,-1
"""

STATS = (
    ",volt1,volt2,amp1,amp2,FQtyL,FQtyR,E1 FFlow,E1 OilT,E1 OilP,E1 RPM,E1 CHT1,E1 CHT2,"
    "E1 CHT3,E1 CHT4,E1 EGT1,E1 EGT2,E1 EGT3,E1 EGT4,OAT,IAS,VSpd,NormAc,AltMSL,timestep,cluster\n"
    "0,31.5,31.7,98.8,18.0,54.0,54.0,227.65,404.5,162.24,3248.0,787.49,748.17,614.79,585.22,"
    "2139.47,1973.37,2003.87,2094.29,47.2,454.97,14160.48,2.92,14744.4,30058,c_9\n"
    "1,0.0,0.0,-157.4,-5.6,0.0,0.0,0.0,-58.0,-14.55,0.0,-304.44,-297.38,-185.61,-199.47,"
    "-328.17,-321.61,-336.31,-333.87,-57.2,-10.64,-32747.37,-2.41,-4324.1,0,c_1\n"
)


def make_arrays() -> dict[int, np.ndarray]:
    rng = np.random.default_rng(0)
    lengths = {1: 8, 2: 6, 7: 10, 9: 5, 11: 12, 20: 7}
    arrays = {}
    for flight_id, n in lengths.items():
        base = np.arange(23, dtype=np.float64) * 10.0
        values = base + rng.integers(0, 8, size=(n, 23))
        arr = np.asfortranarray(values.astype(np.float16))
        arrays[flight_id] = arr
    # Flight 9 has no volt2, amp2 or CHT2 to CHT4, as in 540 real flights.
    arrays[9][:, [1, 3, 11, 12, 13]] = np.nan
    # Flight 11 has two missing seconds in volt1.
    arrays[11][[0, 5], 0] = np.nan
    return arrays


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "flight_header.csv").write_text(HEADER, encoding="utf-8", newline="\n")
    (OUT / "stats.csv").write_text(STATS, encoding="utf-8", newline="\n")
    with open(OUT / "flight_data.pkl", "wb") as f:
        pickle.dump(make_arrays(), f, protocol=3)


if __name__ == "__main__":
    main()
