Values the parts consumed on a repair order with the per location FIFO of
the Romanian stock accounting.

When a part takes its quantity from more than one stock layer, the move is
split into one move per layer, each one at the value of its layer, and every
move keeps its link to the repair order. Without it the part stays on a single
move with no FIFO value.
