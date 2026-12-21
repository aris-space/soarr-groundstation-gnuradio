# 0010 — SDLS on whole frames, service per SPI

**Status:** Accepted

SDLS (CCSDS 355.0-B-2) is applied to the finished transfer frame, not to the
packet inside it: the MAC covers the frame's headers too, so a frame can't be
redirected to another spacecraft or virtual channel without the MAC failing
(rejected: securing the packet before framing, which left the headers
unprotected). What a frame gets is set per security association in the key
database (`none`, `authentication`, `authenticated_encryption`), not in the
blocks, so one receiver handles beacon and session frames, and either
outcome of the open uplink question (authentication only or encryption too)
is a database entry.

**Consequence:** the key database must come after the block that splits
packets into frames (`tc_segmenter`, `tm_frame_encoder`), so that every
frame gets a counter of its own; the receiver reads the SPI before the key
lookup and the rest of the security header after it.
