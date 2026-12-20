"""The error a defense raises when a configuration cannot be built."""


class DefenseConfigurationError(ValueError):
    """A configuration names a defense that does not exist, or one that cannot be set up."""
