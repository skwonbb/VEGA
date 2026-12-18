pragma circom 2.1.0;

// VEGA circuit, RQ3 configuration (LifeSnaps): 3 scalar demographic
// fields, 5 time series of 168 slots (daily series occupy the most recent
// slots), 1 aggregate condition. Template: vega_core.circom.
include "vega_core.circom";

component main {public [rc, vc, nonce_t]} = VEGA(3, 0, 5, 168, 1);
