class DistillerError(Exception):
    """Base error for expected pipeline failures."""


class ConfigurationError(DistillerError):
    """Configuration is missing or invalid."""


class SchemaValidationError(DistillerError):
    """Structured data does not conform to its schema."""


class LLMError(DistillerError):
    """The configured LLM service could not satisfy a request."""


class ParseError(DistillerError):
    """A report could not be parsed."""


class MCPContractError(DistillerError):
    """An MCP request or response violated the tool contract."""


class SkillValidationError(DistillerError):
    """A compiled skill failed the portable contract."""

