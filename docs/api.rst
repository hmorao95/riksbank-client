API reference
=============

Client
------

.. autoclass:: riksbank.RiksbankClient
   :members:
   :undoc-members:
   :show-inheritance:
   :exclude-members: distribution, project_url, default_base_url,
      default_timeout, retry_policy, logger, error_class, key_env, key_params,
      key_header, default_cache_ttl, force_user_agent

Data objects
------------

.. autoclass:: riksbank.SeriesInfo
   :members:

.. autoclass:: riksbank.Group
   :members:

.. autoclass:: riksbank.LatestObservation
   :members:

Exceptions
----------

.. autoexception:: riksbank.RiksbankError
   :show-inheritance:

.. autoexception:: riksbank.RiksbankHTTPError
   :show-inheritance:

.. autoexception:: riksbank.RateLimitExceededError
   :show-inheritance:

.. autoexception:: riksbank.BlockedError
   :show-inheritance:

.. autoexception:: riksbank.SeriesNotFoundError
   :show-inheritance:

Command line
------------

.. autofunction:: riksbank.cli.main

.. autofunction:: riksbank.cli.cli
