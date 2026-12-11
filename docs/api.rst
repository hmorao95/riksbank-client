API reference
=============

Client
------

.. autoclass:: riksbank.RiksbankClient
   :members:
   :undoc-members:
   :show-inheritance:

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

.. autofunction:: riksbank.__main__.main

.. autofunction:: riksbank.__main__.cli
