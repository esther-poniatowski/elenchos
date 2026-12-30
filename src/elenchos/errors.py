"""
Error raised by `elenchos` when a format of the consumer is broken.

The error of the findings profile, `ProfileError`, belongs to the distribution `elenchos-profile`.

Classes
-------
ConfigurationError
    The configuration or the suppressions file of a consumer breaks its published format.
"""


class ConfigurationError(ValueError):
    """The configuration or the suppressions file of a consumer breaks its published format."""
