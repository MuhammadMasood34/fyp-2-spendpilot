import { defineConfig, globalIgnores } from "eslint/config";
import nextVitals from "eslint-config-next/core-web-vitals";
import nextTypescript from "eslint-config-next/typescript";

// Money is whole minor units. These are the ways a float sneaks in.
const noFloats = ["parseFloat", "toFixed"].map((name) => ({
  selector: `CallExpression[callee.property.name='${name}'], CallExpression[callee.name='${name}']`,
  message: "Money is an integer in minor units. Use lib/money.ts.",
}));

export default defineConfig([
  ...nextVitals,
  ...nextTypescript,
  { rules: { "no-restricted-syntax": ["error", ...noFloats] } },
  globalIgnores([".next/**", ".next-demo/**", "next-env.d.ts", "lib/api/schema.d.ts"]),
]);
