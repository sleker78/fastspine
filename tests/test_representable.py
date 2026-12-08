from fastspine.mixins.representable import RepresentableMixin


class _Point(RepresentableMixin):
    def __init__(self, x, y):
        self.x = x
        self.y = y


def test_repr_includes_class_name_and_all_instance_attributes():
    """`__repr__` renders as `ClassName(attr=value, ...)` for every instance attribute."""
    point = _Point(1, 2)

    assert repr(point) == "_Point(x=1, y=2)"


def test_repr_uses_repr_of_attribute_values_not_str():
    """String attributes are shown with quotes, matching `repr()` semantics, not `str()`."""

    class _Named(RepresentableMixin):
        def __init__(self, name):
            self.name = name

    assert repr(_Named("alex")) == "_Named(name='alex')"


def test_str_delegates_to_repr():
    """`__str__` returns the exact same string as `__repr__`."""
    point = _Point(1, 2)

    assert str(point) == repr(point)


def test_repr_with_no_attributes():
    """An instance with an empty `__dict__` still renders without a trailing comma."""

    class _Empty(RepresentableMixin):
        pass

    assert repr(_Empty()) == "_Empty()"
