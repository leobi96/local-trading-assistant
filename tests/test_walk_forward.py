from local_trading_assistant.backtesting.walk_forward import split_dataset


def test_dataset_split_is_chronological_and_disjoint(rising_candles):
    split = split_dataset(rising_candles, 0.6, 0.2)
    assert len(split.development) == 108
    assert len(split.validation) == 36
    assert len(split.out_of_sample) == 36
    assert split.development["timestamp"].max() < split.validation["timestamp"].min()
    assert split.validation["timestamp"].max() < split.out_of_sample["timestamp"].min()
