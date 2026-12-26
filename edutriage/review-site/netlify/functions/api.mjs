import { getStore } from "@netlify/blobs";
import { createApp } from "../lib/app.mjs";

// Kept while the function stays in memory. The stores below must not be: see createApp.
const cache = new Map();

export default async (request) =>
  createApp({
    content: getStore({ name: "review-content", consistency: "strong" }),
    reviews: getStore({ name: "review-answers", consistency: "strong" }),
    adminKey: process.env.REVIEW_ADMIN_KEY,
    cache,
  })(request);

export const config = { path: "/api/*" };
