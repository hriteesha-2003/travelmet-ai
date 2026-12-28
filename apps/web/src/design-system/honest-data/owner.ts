import { createContext, useContext } from "react";

import type { Owner } from "./source";

/** Whose estimates the badges below describe (T-408): "theirs" on a shared trip. */
export const EstimateOwner = createContext<Owner>("yours");

export const useEstimateOwner = () => useContext(EstimateOwner);
