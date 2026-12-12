from sqlalchemy.engine import make_url

from fastspine.database.engine import DBConfig, DBServices


def test_get_db_config_returns_instance_with_all_fields_from_dict():
    """`get_db_config` builds a `DBConfig` from a dict without raising, and keeps all fields."""
    config_dict = {
        "dbname": "mydb",
        "user": "myuser",
        "host": "localhost",
        "password": "secret",  #
        "service": DBServices.POSTGRES,
        "port": 5432,
        "autocommit": False,
    }

    db_config = DBConfig.get_db_config(config_dict)

    assert isinstance(db_config, DBConfig)
    assert db_config.dbname == "mydb"
    assert db_config.user == "myuser"
    assert db_config.host == "localhost"
    assert db_config.password.get_secret_value() == "secret"
    assert db_config.service == DBServices.POSTGRES
    assert db_config.port == 5432


def test_get_db_config_returns_same_instance_when_already_a_dbconfig():
    """`get_db_config` passes an existing `DBConfig` instance through unchanged."""
    db_config = DBConfig(dbname="mydb", user="myuser", host="localhost", port=5432)

    assert DBConfig.get_db_config(db_config) is db_config


def test_connection_url_escapes_special_characters_in_password():
    """A password containing `@`, `:`, `/` and `%` must round-trip unchanged through `make_url`."""
    password = "p@ss:w/rd%"  # noqa: S105
    db_config = DBConfig(dbname="mydb", user="myuser", host="localhost", port=5432, password=password)

    parsed = make_url(db_config.connection_url())

    assert parsed.password == password
