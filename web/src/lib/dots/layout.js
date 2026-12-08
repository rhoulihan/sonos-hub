/**
 * Where now playing's cover art sits on the display, for the frames that leave room for it, the
 * art that is sampled for it and the painter that draws it.
 */

/** The art's cells: display columns and rows 0 to ART_CELLS − 1. */
export const ART_CELLS = 32
/** The art's side in dots: two to a cell, which the painter draws at half the pitch. */
export const ART_DOTS = 2 * ART_CELLS
