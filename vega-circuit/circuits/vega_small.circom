pragma circom 2.1.0;

// Small VEGA instance for operator / aggregate truth-table tests.
include "vega_core.circom";

component main {public [rc, vc, nonce_t]} = VEGA(2, 1, 2, 4, 1);
