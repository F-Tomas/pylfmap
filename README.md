# pylfmap

This code provides a python interface for the [LFmap](https://github.com/epolisensky/LFmap) galaxy radio sky map generator. For more about LFmap read [here](https://leo.phys.unm.edu/~lwa/memos/memo/lwa0111.pdf). With the pylfmap class one can use all the features provided by the [healpy](https://github.com/healpy/healpy) (or other relevant python packages).

## Install

The most convenient install method is to use pip which retrieves the latest version of the software and also takes care of any missing dependencies:

        pip install pylfmap

or install using the git:

        pip install git+https://github.com/F-Tomas/pylfmap

Alternatively, clone the directory and run the setup.py:

        git clone https://github.com/F-Tomas/pylfmap
        python setup.py install
        
Importing `pylfmap` does not download, compile or generate maps. On the first construction of `LFmap()` (or explicit call to `initialize()`), the original C LFmap model is downloaded and compiled if necessary, and missing sky maps from 30 to 80 MHz in 0.1 MHz steps are generated. Existing nonempty maps are reused.

The first initialization requires Git, a C compiler and CFITSIO development headers and libraries. On Ubuntu, install `build-essential libcfitsio-dev pkg-config`, or use a Conda environment with `c-compiler` and `cfitsio`. The build honors `CC`, `CPPFLAGS`, `CFLAGS` and `LDFLAGS`, locates CFITSIO in the active environment or with pkg-config, and handles the original legacy C entry point without modifying the downloaded source. Compilation failures stop initialization immediately.

```python
from pylfmap import LFmap

model = LFmap()
sky = model.generate(60.0)
```

Map generation requires a writable package directory. The cache location remains unchanged from previous versions.

## Examples

Checkout the `working_example.ipynb` jupyter notebook example.


