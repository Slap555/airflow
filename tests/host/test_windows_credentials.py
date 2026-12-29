from runtime.host.windows import credentials


class FakeVault:
    def __init__(self) -> None:
        self.values: dict[str, bytes] = {}
        self.presence_only: list[str] = []

    def read(self, target: str, *, presence_only: bool = False) -> bytes | bool | None:
        if presence_only:
            self.presence_only.append(target)
            return target in self.values
        return self.values.get(target)

    def write(self, target: str, value: bytes) -> bool:
        self.values[target] = value
        return True


def test_registry_scoped_credential_round_trip() -> None:
    vault = FakeVault()
    name = "OPENROUTER_API_KEY"
    assert not credentials.stored(name, vault)
    assert credentials.store(name, "dummy-value", vault)
    assert vault.values == {"Airflow/OPENROUTER_API_KEY": b"dummy-value"}
    assert credentials.stored(name, vault)
    assert vault.presence_only == ["Airflow/OPENROUTER_API_KEY"] * 2
    assert credentials.get(name, vault) == "dummy-value"
    assert credentials.store(name, "replacement", vault)
    assert credentials.get(name, vault) == "replacement"


def test_rejects_unknown_names_and_invalid_blobs() -> None:
    vault = FakeVault()
    assert not credentials.store("UNKNOWN", "dummy-value", vault)
    for value in ("", "a\nb", "a\0b", "x" * 2561):
        assert not credentials.store("OPENROUTER_API_KEY", value, vault)
    assert not vault.values
    assert credentials.get("UNKNOWN", vault) is None
    assert not credentials.stored("UNKNOWN", vault)


def test_invalid_utf8_never_escapes_vault() -> None:
    vault = FakeVault()
    vault.values["Airflow/OPENROUTER_API_KEY"] = b"\xff"
    assert credentials.get("OPENROUTER_API_KEY", vault) is None
