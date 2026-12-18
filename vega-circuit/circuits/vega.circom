pragma circom 2.1.0;

// VEGA circuit, RQ2 configuration: 26 scalar profile fields, 5 comparison
// conditions, no time series. Template and constraints: vega_core.circom.
include "vega_core.circom";

component main {public [rc, vc, nonce_t]} = VEGA(26, 5, 0, 1, 0);
