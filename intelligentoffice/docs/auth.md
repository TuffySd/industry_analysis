### 1. Login to get JWT token
curl -X POST http://localhost:9000/api/auth/login \
-H "Content-Type: application/json" \
-d '{"username": "admin", "password": "000000"}'

#### Response: 
```json
{"access_token":"eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.eyJzdWIiOiJiMjJkNDE2Yy01NWJmLTQ4MjgtOWQxZS1iMGJlY2I4NTczNDIiLCJleHAiOjE3NzQyNTIwMzJ9.NF_Tfn2c5s-FsY4wEVDDbp-VTu1otSbHKB7USUbn-ic","token_type":"bearer","user":{"username":"admin","email":"admin@example.com","id":"b22d416c-55bf-4828-9d1e-b0becb857342","created_at":"2026-03-09T02:09:20"}}
```


### 2. Create a session (use token from step 1)
curl -X POST http://localhost:9000/api/sessions \
-H "Content-Type: application/json" \
-H "Authorization: Bearer eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.eyJzdWIiOiJiMjJkNDE2Yy01NWJmLTQ4MjgtOWQxZS1iMGJlY2I4NTczNDIiLCJleHAiOjE3NzQyNTIwMzJ9.NF_Tfn2c5s-FsY4wEVDDbp-VTu1otSbHKB7USUbn-ic" \
-d '{"title": "Test Chat 1"}'

#### Response: 
```json
{"id":"86153341-8c4f-49bb-8068-52f2507a9ac4","user_id":"b22d416c-55bf-4828-9d1e-b0becb857342","title":"Test Chat 1","created_at":"2026-03-09T02:19:44","updated_at":"2026-03-09T02:19:44"}
```
```json
{"id":"31cf3eca-87c9-43c1-aa7d-bf5d9970dc7b","user_id":"b22d416c-55bf-4828-9d1e-b0becb857342","title":"Test Chat 2","created_at":"2026-03-09T08:15:34","updated_at":"2026-03-09T08:15:34"}
```

