# Demonstration

It takes about five minutes. Rehearse it on the computer you will use, and do not update that computer afterwards.

## 1. The prepared repair

1. Open Kinora Operator, then **Start**.
2. Choose **Run the demonstration**. Five steps appear one after the other:
   a fresh copy, its tests fail, diagnosis and repair, the same tests pass, and the tests were not changed.
3. Open **What was changed**: a wrong file name in `app.py` and a stray comma in `data/invoices.json`.
4. Open **What Operator tried**. One attempt did not help. That is normal; leave it in.
5. Choose **Run it again**. It starts from a new copy each time.

Say: "This is a prepared example with two faults. The repair is done live by the engine in this program. The tests are the
same before and after."

## 2. The emergency stop

1. Choose **Emergency stop**, or press Ctrl+Shift+X.
2. Choose **Run it again**. It is refused.
3. Choose **Release**.

## 3. Around the program

Choose **Advanced** for these pages.

- **Infrastructure**, *Check now*: processor, memory and disks of this computer. It proposes and changes nothing.
- **Security**: paste a configuration, or show the example incident. The example is invented and says so.
- **Activity log**: every step of the demonstration, with who did it.

## 4. Optional: a project of your own

Rehearse this one first. Add the folder under **Autonomous**, workspaces. Then write: *Fix the failing tests in C:\path\to\project*.
If Operator is not sure about a repair, it saves a proposal and does not change the project.

## Do not

- take a fault from the audience. It repairs few unfamiliar faults; see the release notes;
- say that it repairs software in general, or that it is safe to leave alone;
- point it at a customer's code. Project code runs with your user rights.

## If something goes wrong

Show the result as it is and use the activity log to explain it. Do not start a second attempt on a changed computer.
