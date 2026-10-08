"""Throwaway probe: verify the documented Python 3.14 / pandas import crash."""
import sys

print("python", sys.version)
import numpy
print("numpy", numpy.__version__)
import pandas
print("pandas", pandas.__version__)
import scipy
print("scipy", scipy.__version__)
print("IMPORT_OK")