"""
Former path of the interface of the findings profile, kept until no producer imports it.

The interface moved to the module `elenchos_profile` of the distribution `elenchos-profile`. This
module re-exports its names, so that a producer pinning a newer commit of Elenchos keeps its
imports until it moves onto `elenchos_profile`.
"""

# The names and their list come from `elenchos_profile` alone, so that the two modules cannot
# drift apart before this one is removed.
from elenchos_profile import *  # pylint: disable=wildcard-import
from elenchos_profile import __all__
