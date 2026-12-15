import assert from "node:assert/strict"
import test from "node:test"

import { hasPdfEnvelope } from "../src/lib/api/pdf-validation.ts"

test("download requires a PDF response with a complete trailer", async () => {
  const pdf = { type: "application/pdf" }
  const body = "%PDF-1.4\n" + "x".repeat(2048) + "\n%%EOF\n"
  assert.equal(await hasPdfEnvelope(new Blob([body], pdf)), true)
  assert.equal(await hasPdfEnvelope(new Blob([body], { type: "text/html" })), false)
  assert.equal(await hasPdfEnvelope(new Blob(["<html>Login</html>"], pdf)), false)
  assert.equal(await hasPdfEnvelope(new Blob([body.slice(0, -6)], pdf)), false)
  assert.equal(await hasPdfEnvelope(new Blob([], pdf)), false)
})
