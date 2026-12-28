// Motion's animation and layout features, in their own chunk so the first page loads
// without them (T-405). MotionRoot loads this file once the app has started.
export { domMax as default } from "motion/react";
