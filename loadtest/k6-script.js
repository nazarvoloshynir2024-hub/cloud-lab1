import http from 'k6/http';
import { sleep, check } from 'k6';

const BASE_URL = 'http://cloud-lab1-alb-1447480302.eu-north-1.elb.amazonaws.com';

export const options = {
  stages: [
    { duration: '1m', target: 50 },
    { duration: '3m', target: 50 },
    { duration: '1m', target: 0 },
  ],
};

export default function () {
  let resList = http.get(`${BASE_URL}/items`);
  check(resList, { 'list status was 200': (r) => r.status === 200 });

  let payload = JSON.stringify({ name: 'Load Test Item', description: 'Testing AutoScaling' });
  let params = { headers: { 'Content-Type': 'application/json' } };
  let resCreate = http.post(`${BASE_URL}/items`, payload, params);
  check(resCreate, { 'create status was 201': (r) => r.status === 201 });

  sleep(0.5);
}
