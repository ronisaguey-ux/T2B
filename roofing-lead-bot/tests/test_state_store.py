from state_store import load_state, save_state

def test_sqlite_save_load():
    # Verify starting empty
    assert load_state() == {}

    # Save mapping item
    save_state({"+123": {"context": "init"}})
    
    # Reload and assert
    loaded = load_state()
    assert "+123" in loaded
    assert loaded["+123"]["context"] == "init"
