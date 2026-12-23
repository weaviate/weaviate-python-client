weaviate.classes
================

.. automodule:: weaviate.classes
   :members:
   :undoc-members:
   :show-inheritance:
   :private-members:

weaviate.classes.aggregate
^^^^^^^^^^^^^^^^^^^^^^^^^^

.. automodule:: weaviate.classes.aggregate
   :members:
   :undoc-members:
   :show-inheritance:
   :private-members:

weaviate.classes.backup
^^^^^^^^^^^^^^^^^^^^^^^

.. automodule:: weaviate.classes.backup
   :members:
   :undoc-members:
   :show-inheritance:
   :private-members:

weaviate.classes.batch
^^^^^^^^^^^^^^^^^^^^^^

.. automodule:: weaviate.classes.batch
   :members:
   :undoc-members:
   :show-inheritance:
   :private-members:

weaviate.classes.config
^^^^^^^^^^^^^^^^^^^^^^^

.. automodule:: weaviate.classes.config
   :members:
   :undoc-members:
   :show-inheritance:
   :private-members:

.. _provider-factory-migration:

Migrating removed provider factories
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~

Use keyword arguments when migrating. The collection-level Google and AWS factories bind some positional arguments differently from their replacements.

.. list-table:: Provider factory replacements
   :header-rows: 1

   * - Removed factory
     - Replacement
   * - ``Configure.Generative.google`` and ``Reconfigure.Generative.google``
     - Use ``google_vertex`` with the original ``project_id`` and keyword options, including any explicit ``api_endpoint``. For the Gemini Developer API, ``google_gemini`` takes ``model`` instead of ``model_id``, writes an empty ``projectId``, and does not accept ``api_endpoint``.
   * - Query-time ``GenerativeConfig.google``
     - Use ``GenerativeConfig.google_vertex`` to keep ``api_endpoint`` omitted or preserve an endpoint override. Use ``GenerativeConfig.google_gemini`` to select the Gemini Developer API explicitly: it fixes the host to ``generativelanguage.googleapis.com`` and does not accept ``api_endpoint``.
   * - ``Configure.Generative.aws`` and ``Reconfigure.Generative.aws``
     - Use ``aws_bedrock(model=..., region=...)`` for a Bedrock model or ``aws_sagemaker(region=..., endpoint=...)`` for a SageMaker deployment. Do not pass ``service`` to either replacement.
   * - ``Configure.Vectors.text2vec_google`` and ``Configure.Vectors.text2vec_google_aistudio``
     - Use ``text2vec_google_vertex`` for Vertex AI and ``text2vec_google_gemini`` for the Gemini Developer API.
   * - ``Configure.Vectors.text2vec_aws``
     - Use ``text2vec_aws_bedrock(model=..., region=...)`` for Bedrock or ``text2vec_aws_sagemaker(endpoint=..., region=...)`` for SageMaker. Drop ``service`` from both calls. Drop ``endpoint`` for Bedrock and ``model`` for SageMaker, even if you passed them as ``None``.
   * - ``Configure.Vectors.multi2vec_aws``
     - Use ``multi2vec_aws_bedrock``. Keep the same image and text fields and any weights.
   * - ``Configure.Vectors.text2vec_gpt4all``
     - Use ``Configure.Vectors.custom`` with the same module and vector settings, as shown below.

Query-time ``GenerativeConfig.aws`` remains deprecated but available: omit ``service`` or pass an empty string to inherit the collection's AWS service. Use ``GenerativeConfig.aws_bedrock`` or ``GenerativeConfig.aws_sagemaker`` to select a service explicitly.

To keep using GPT4All, pass the same ``name``, ``source_properties``, ``vector_index_config``, and ``quantizer`` as before. Set ``vectorizeClassName`` to the previous ``vectorize_collection_name`` value (``True`` by default). For example:

.. code-block:: python

   from weaviate.classes.config import Configure

   vector_config = Configure.Vectors.custom(
       name="article",
       module_name="text2vec-gpt4all",
       module_config={"vectorizeClassName": True},
       source_properties=["body"],
   )

weaviate.classes.data
^^^^^^^^^^^^^^^^^^^^^

.. automodule:: weaviate.classes.data
   :members:
   :undoc-members:
   :show-inheritance:
   :private-members:

weaviate.classes.debug
^^^^^^^^^^^^^^^^^^^^^^

.. automodule:: weaviate.classes.debug
   :members:
   :undoc-members:
   :show-inheritance:
   :private-members:

weaviate.classes.generics
^^^^^^^^^^^^^^^^^^^^^^^^^

.. automodule:: weaviate.classes.generics
   :members:
   :undoc-members:
   :show-inheritance:
   :private-members:

weaviate.classes.init
^^^^^^^^^^^^^^^^^^^^^

.. automodule:: weaviate.classes.init
   :members:
   :undoc-members:
   :show-inheritance:
   :private-members:

weaviate.classes.query
^^^^^^^^^^^^^^^^^^^^^^

.. automodule:: weaviate.classes.query
   :members:
   :undoc-members:
   :show-inheritance:
   :private-members:

weaviate.classes.rbac
^^^^^^^^^^^^^^^^^^^^^

.. automodule:: weaviate.classes.rbac
   :members:
   :undoc-members:
   :show-inheritance:
   :private-members:

weaviate.classes.tenants
^^^^^^^^^^^^^^^^^^^^^^^

.. automodule:: weaviate.classes.tenants
   :members:
   :undoc-members:
   :show-inheritance:
   :private-members:
