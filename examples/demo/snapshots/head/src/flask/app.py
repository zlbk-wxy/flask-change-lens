def _format(x):
    x = repr(x)
    return str(x)


def f(
    x,
    *, debug=False,
):
    if debug:
        return f"debug: {_format(x)}"
    return _format(x)


class App:
    def new(self):
        return f("demo")
