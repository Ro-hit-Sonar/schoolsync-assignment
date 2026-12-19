"""The steps of each request, in order: call the rules, call the database code, own the request's
transactions. (Two small ones live in the database code: reading raw rows through a server-side
cursor, and claiming a build job.)"""
