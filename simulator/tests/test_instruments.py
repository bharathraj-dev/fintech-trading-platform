from simulator.instruments import SIMULATED_INSTRUMENTS


def test_simulated_catalog_has_stable_unique_ids_and_simulated_venue():
    ids = [instrument.instrument_id for instrument in SIMULATED_INSTRUMENTS]

    assert len(ids) == len(set(ids))
    assert ids == [instrument.instrument_id for instrument in SIMULATED_INSTRUMENTS]
    assert all(instrument.venue == "SIMULATED" for instrument in SIMULATED_INSTRUMENTS)