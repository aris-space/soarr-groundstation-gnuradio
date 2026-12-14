# Copyright 2020 Free Software Foundation, Inc.
#
# This file is part of GNU Radio
#
# SPDX-License-Identifier: GPL-3.0-or-later
#

########################################################################
# Check if there is C++ code at all
########################################################################
if(NOT soarr_sources)
    message(STATUS "No C++ sources... skipping python bindings")
    return()
endif(NOT soarr_sources)

########################################################################
# Check for pygccxml
########################################################################
gr_python_check_module_raw("pygccxml" "import pygccxml" PYGCCXML_FOUND)

include(GrPybind)

########################################################################
# Python Bindings
########################################################################

list(APPEND soarr_python_files python_bindings.cc)

gr_pybind_make_oot(soarr ../../.. gr::soarr "${soarr_python_files}")

install(
    TARGETS soarr_python
    DESTINATION ${GR_PYTHON_DIR}/gnuradio/soarr
    COMPONENT pythonapi)
