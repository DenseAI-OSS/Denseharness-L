---
name: constrained-placement
description: Seat and release objects and withdraw the gripper when openings, supports, or nearby placements restrict access.
---

1. **Plan the route and order.** Choose a clear approach and retreat before picking a placement order. Fill deeper positions first if they are accessible from the clear side and nearer placements would block them. Approach a partly covered opening from its open side with the wrist trailing. If an obstruction can swing into the route, choose another route or verify that it is secured before picking up the load.

2. **Steady the container and keep the opening clear.** When steadying a container with a narrow opening for filling, position its body far enough between the fingers for both pads to engage opposite sides below the rim, and keep the holding fingers and wrist clear of the opening and the other arm's insertion and retreat paths.

3. **Align the held point.** To align a point away from the jaw center, measure its position `p` at the current link pose `(t, R)`. Its local offset is `s = R.T @ (p - t)`. To put that point at `goal` with rotation `R_goal`, target the link at `goal - R_goal @ s`. Measure again if the grasp changes.

4. **Lower and verify seating.** For a thin part entering a slot, look along the insertion direction and check that both ends of the entering edge fit between the walls. If descent stops on a tracking error, keep holding the object and re-observe. Before releasing, check alignment and seating from a view that shows the contact. Use an oblique view to judge depth and the other wrist if the held object blocks the view. Before covering placed parts, compare how far equivalent parts protrude and reseat any part resting on an edge.

5. **Release and correct the placement if needed.** Hold the wrist pose and open the jaws slightly. Open fully once the object stays stable on its support. If it shifts as the jaws open, secure it and lift it clear before reseating it. If the grasp prevents seating, regrasp on a stable support or hand off in clear space. Keep the support and other settled objects in place during corrections.

6. **Withdraw after release.** Use `cam_head` and a wrist view from the same `observe` call to confirm that the tip and outer side of each finger clear placed objects and their container or support along the entire retreat path. Keep the wrist orientation fixed during withdrawal. If a placed object or its support shifts during withdrawal, stop and re-observe before moving again.

7. **Reuse verified paths.** For repeated placements with similar geometry, save the first verified approach and retreat relative to the receiving feature. Reuse them after checking clearance for the next object.
