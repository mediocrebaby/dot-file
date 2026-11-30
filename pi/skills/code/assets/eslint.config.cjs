const globals = require("globals");

const environment = process.env.CODE_QUALITY_JS_ENV || "neutral";
const runtimeGlobals = environment === "neutral" ? {} : globals[environment];

module.exports = [
  {
    files: ["**/*.{js,mjs,cjs,jsx}"],
    languageOptions: {
      ecmaVersion: "latest",
      sourceType: "module",
      parserOptions: { ecmaFeatures: { jsx: true } },
      globals: runtimeGlobals,
    },
    rules: {
      "no-undef": "error",
      "no-unused-vars": [
        "warn",
        { args: "after-used", argsIgnorePattern: "^_" },
      ],
      "no-redeclare": "error",
      "no-dupe-args": "error",
      "no-dupe-keys": "error",
      "no-dupe-class-members": "error",
      "no-duplicate-case": "error",
      "no-unreachable": "error",
      "no-unsafe-finally": "error",
      "no-constant-condition": "error",
      "no-self-assign": "error",
      "no-sparse-arrays": "error",
      "valid-typeof": "error",
      "constructor-super": "error",
      "no-this-before-super": "error",
    },
  },
  { files: ["**/*.cjs"], languageOptions: { sourceType: "commonjs" } },
];
