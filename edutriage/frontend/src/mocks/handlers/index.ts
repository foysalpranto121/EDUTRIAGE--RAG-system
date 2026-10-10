import { coreHandlers } from "./core";
import { researchHandlers } from "./research";
import { annotationHandlers } from "./annotation";

export const handlers = [...coreHandlers, ...researchHandlers, ...annotationHandlers];
