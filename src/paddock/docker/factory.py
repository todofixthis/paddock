from collections.abc import Mapping

from paddock.config.model import BuildConfig
from paddock.docker.build import ImageBuilder
from paddock.docker.pull import ImagePuller, PullLog
from paddock.docker.source import BuildPolicy, ImageSource


class ImageSourceFactory:
    """Picks how a run keeps its image current from the ``build`` config."""

    @staticmethod
    def from_config(
        build_config: BuildConfig,
        *,
        agent_build_args: dict[str, str],
        environ: Mapping[str, str],
    ) -> ImageSource:
        """
        Return the image source a ``build`` config asks for.

        A ``dockerfile`` builds the image; without one, the policy pulls it
        (ADR 013).

        Args:
            build_config: A ``build`` table: the merged config's, or a
                server's.
            agent_build_args: The agent's build args, which ``build.args``
                overrides.
            environ: Environment variable mapping, for the pull log's path.

        Returns:
            An ``ImageBuilder`` or an ``ImagePuller``.
        """
        policy = BuildPolicy(build_config.policy)
        dockerfile = build_config.dockerfile
        if dockerfile is None:
            return ImagePuller(
                policy=policy, log=PullLog(PullLog.default_path(environ))
            )
        return ImageBuilder(
            policy=policy,
            dockerfile=dockerfile,
            context=build_config.context or dockerfile.parent,
            build_args={**agent_build_args, **build_config.args},
        )
