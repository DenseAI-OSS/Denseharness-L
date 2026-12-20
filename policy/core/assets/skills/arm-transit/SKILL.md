---
name: arm-transit
description: Plan robot arm routes and check clearance for transit and approach, including moves with an empty gripper.
---

1. Check overhead and side clearance for the elbow, forearm, gripper, and load along the whole route. Before leaving a delicate placement, choose a clear parked pose and a working side for the next move that keeps the arm sweep away from it. If one arm can reach both ends of a move and keep the object stable, keep the other arm clear.

2. If the active wrist camera cannot show the relevant outline of its arm, gripper, or held object, use the other wrist camera for an external view. Reposition the observing arm if needed while keeping the active arm still.

3. Before crossing a known obstacle, stage outside its footprint at the intended wrist orientation and gripper opening. Use a clear side view to check lateral clearance. For the crossing batch, pass `vertical_clearance` with matching pixels for the lowest fingers or load points and the highest obstacle points along the path, using `cam_head` and the chosen wrist from one fresh capture. Leave margin for measurement and motion error. If the check rejects the batch, raise or reroute and capture again. Keep the verified wrist orientation and gripper command, using short waypoints near obstacles. Recheck after posture or object changes.

4. Lift along the source opening's exit direction at the grasp orientation and verify that the whole object clears the source rim. After contact, withdraw along the clear approach direction with the wrist steady. Get the fingers and wrist past nearby rims, supports, and already placed objects before opening wider. In both cases, finish withdrawing before turning or moving sideways. Stage entirely outside a restricted destination on its clearest side. Recheck grasp and clearance for the gripper and load, including any open lid. Align and enter along the opening axis in a separate move. Keep wrist orientation through tight gaps. Test an uncertain wrist angle in clear space before pickup.

5. If `execute_actions` reports `ik_failed`, replan from the returned `state` and try another orientation, approach point, or arm. For uncertain transit, pass `max_position_error_m` with an error limit suited to the route. After a tracking pause, observe the reached pose before resuming. After a missed waypoint, recover through verified clear space before trying a new approach.
