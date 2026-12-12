from config.environment import load_project_environment


def test_load_project_environment_reads_repository_env_file(tmp_path, monkeypatch):
    env_file = tmp_path / ".env"
    env_file.write_text("DJANGO_DEBUG=true\nSUPA_PUBLIC_BASE_URL=https://supa.example.test\n")
    monkeypatch.delenv("DJANGO_DEBUG", raising=False)
    monkeypatch.delenv("SUPA_PUBLIC_BASE_URL", raising=False)

    assert load_project_environment(tmp_path) is True
    assert __import__("os").environ["DJANGO_DEBUG"] == "true"
    assert __import__("os").environ["SUPA_PUBLIC_BASE_URL"] == "https://supa.example.test"


def test_load_project_environment_does_not_override_exported_values(tmp_path, monkeypatch):
    (tmp_path / ".env").write_text("DJANGO_DEBUG=false\n")
    monkeypatch.setenv("DJANGO_DEBUG", "true")

    load_project_environment(tmp_path)

    assert __import__("os").environ["DJANGO_DEBUG"] == "true"
