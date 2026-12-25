# 21. Sign in at the ingress, decide permissions in the application

## Context

The application had no authentication: whoever could reach it could change or delete every booking and room, and read who had booked what. That is fine for a drill on a throw-away cluster and not for anything that other people can reach.

## Options

- A user table, passwords and sessions in the application.
- An OpenID Connect library in the application.
- An OpenID Connect proxy in front of it, for example oauth2-proxy, with the permissions in the application.

## Decision

The third one, switched on with `auth.enabled` and off by default. The ingress asks the proxy about every request and passes the verified email address on in `X-Auth-Request-Email`. The backend (`backend/app/auth.py`) answers 401 without it. Everybody who is signed in can read and book, a booking can be changed by the person who made it, and rooms and the bookings of other people only by the addresses in `auth.admins`.

## Consequences

- No password and no token ever reaches the application, and the campus keeps its own sign-in.
- **The header is trusted, so nothing else may reach the backend.** The ingress overwrites what a client sends, the nginx of the frontend removes it, and the network policy has to be on to stop other pods. The chart refuses `auth.enabled` with another ingress class, because the annotations would be ignored there and the application would be open.
- Bookings from before the switch have no owner, so only an administrator can change them.
- "Booked by" stays free text. It says who the booking is for, and the owner is stored separately and not shown.
- The permissions are covered by tests. The setup with a real proxy and identity provider has not been run.

## What I would do in production

Groups from the identity provider instead of a list of administrators, an audit log of who changed what, and a signed token that the backend verifies itself instead of a header that it has to trust.
