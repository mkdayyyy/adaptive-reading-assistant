import { readFileSync } from 'node:fs';
import Ajv from 'ajv';

export const schemas = JSON.parse(readFileSync(new URL('../contracts/schemas.json', import.meta.url), 'utf8'));
const ajv = new Ajv({ allErrors: true, strict: true, strictTypes: false });
ajv.addSchema(schemas);
const validators = new Map();

export class ContractError extends Error {
  constructor(name, issues) {
    super(`Payload does not satisfy ${name}`);
    this.name = 'ContractError';
    this.issues = issues;
  }
}

/** Validate without coercing, deleting fields or inserting defaults. */
export function validate(name, data) {
  if (!Object.hasOwn(schemas.$defs, name)) throw new Error(`Unknown contract: ${name}`);
  if (!validators.has(name)) validators.set(name, ajv.compile({ $ref: `${schemas.$id}#/$defs/${name}` }));
  const validator = validators.get(name);
  if (!validator(data)) throw new ContractError(name, structuredClone(validator.errors));
  return data;
}
