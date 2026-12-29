from paddock.config.fields import CONFIG_FIELDS, allowlist_directives
from paddock.config.model import BuildConfig, Config


def test_directives_include_top_level_keys() -> None:
    """Every top-level config key is a valid directive."""
    directives = set(allowlist_directives())
    assert {"agent", "agents", "build", "image", "network", "volumes"} <= directives


def test_directives_include_nested_build_keys() -> None:
    """Nested build keys are emitted dotted."""
    directives = set(allowlist_directives())
    assert {
        "build.args",
        "build.context",
        "build.dockerfile",
        "build.policy",
    } <= directives


def test_directives_match_declaration() -> None:
    """No directive exists outside the declaration (no private reflection)."""
    expected = {
        d
        for key, subs in CONFIG_FIELDS.items()
        for d in ([key] + [f"{key}.{s}" for s in subs])
    }
    assert set(allowlist_directives()) == expected


def test_config_model_fields_match_config_fields() -> None:
    """The merged config's model has exactly the keys CONFIG_FIELDS declares."""
    assert set(Config.model_fields) == set(CONFIG_FIELDS)
    assert set(BuildConfig.model_fields) == set(CONFIG_FIELDS["build"])
