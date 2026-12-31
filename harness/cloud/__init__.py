"""The harness on AWS.

  door     the only part the internet can reach: checks a message, puts it in a queue
  worker   takes messages from the queues, and wakes up on a timer
  __main__ the owner's commands, run from their own computer
"""
