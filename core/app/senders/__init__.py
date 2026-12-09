"""Everything that can reach a client lives in this folder, and every function here calls ensure_allowed() BEFORE it
touches the network. While OUTBOUND_ENABLED is off each one raises OutboundDisabled and no request is made."""
