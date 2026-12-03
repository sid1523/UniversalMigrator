import numpy as np

def multiply(a, b):
    return np.matmul(a.astype(np.int64), b.astype(np.int64))
