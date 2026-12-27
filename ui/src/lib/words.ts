/** Values as people read them. Apart from the rest of the API so that tests can load it without a browser. */
export const str = (value: unknown) => (value === null || value === undefined ? "" : String(value));
export const num = (value: unknown) => (typeof value === "number" ? String(Number(value.toPrecision(4))) : str(value));
