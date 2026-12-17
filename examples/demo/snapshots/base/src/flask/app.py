def _format(x):
    return str(x)


def f(
    x,
):
    return _format(x)


class App:
    def old(self):
        return f("demo")
